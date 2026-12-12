/* Plain C11 that also compiles as C++, so a toolkit module written in C++
 * builds it into itself (Toolkits/Qt/Drawing.cpp). */
#include "Canvas2DList.h"

#include <math.h>
#include <stdlib.h>
#include <string.h>

void btrcCanvasListReset(BtrcCanvasList *list) {
	free(list->numbers);
	for (int index = 0; index < list->imageCount; ++index) { free(list->images[index].pixels); }
	memset(list, 0, sizeof *list);
}

void btrcCanvasListNumber(BtrcCanvasList *list, double value) {
	list->checked = false;
	if (list->refused) { return; }
	if (list->count == list->capacity) {
		int capacity = list->capacity ? list->capacity * 2 : 256;
		double *grown = list->count < BTRC_CANVAS_NUMBER_LIMIT ? (double *)realloc(list->numbers, (size_t)capacity * sizeof *grown) : NULL;
		if (!grown) { list->refused = true; return; }
		list->numbers = grown;
		list->capacity = capacity;
	}
	list->numbers[list->count++] = value;
}

void btrcCanvasListImage(BtrcCanvasList *list, const unsigned char *rgba, int width, int height) {
	list->checked = false;
	if (list->refused) { return; }
	if (!rgba || width <= 0 || height <= 0 || width > 16384 || height > 16384 || list->imageCount == BTRC_CANVAS_IMAGE_LIMIT) { list->refused = true; return; }
	size_t length = (size_t)width * (size_t)height * 4u;
	unsigned char *copy = (unsigned char *)malloc(length);
	if (!copy) { list->refused = true; return; }
	memcpy(copy, rgba, length);
	BtrcCanvasImage image = {copy, width, height};
	list->images[list->imageCount++] = image;
}

/* A cursor over the numbers that refuses to read past the end. */
typedef struct Reader {
	const double *numbers;
	int count;
	int at;
	bool bad;
} Reader;

static const double *take(Reader *reader, int count) {
	if (reader->bad || count < 0 || count > reader->count - reader->at) { reader->bad = true; return NULL; }
	const double *start = reader->numbers + reader->at;
	for (int index = 0; index < count; ++index) { if (!isfinite(start[index])) { reader->bad = true; return NULL; } }
	reader->at += count;
	return start;
}

/* A whole number in [low, high], or -1 with the reader marked bad. */
static int whole(Reader *reader, int low, int high) {
	const double *value = take(reader, 1);
	if (!value || *value < (double)low || *value > (double)high || *value != floor(*value)) { reader->bad = true; return -1; }
	return (int)*value;
}

static int stepPoints(int code) {
	switch (code) {
	case BTRC_CANVAS_MOVE: case BTRC_CANVAS_LINE: return 2;
	case BTRC_CANVAS_QUAD: return 4;
	case BTRC_CANVAS_CUBIC: return 6;
	case BTRC_CANVAS_CLOSE: return 0;
	default: return -1;
	}
}

static bool takePath(Reader *reader, BtrcCanvasShape *shape) {
	int count = whole(reader, 0, BTRC_CANVAS_NUMBER_LIMIT);
	const double *steps = take(reader, count);
	if (reader->bad) { return false; }
	for (int at = 0; at < count;) {
		int code = steps[at] == floor(steps[at]) && steps[at] >= 0.0 && steps[at] <= 4.0 ? (int)steps[at] : -1;
		int points = stepPoints(code);
		if (points < 0 || points > count - at - 1 || (at == 0 && code != BTRC_CANVAS_MOVE)) { reader->bad = true; return false; }
		at += 1 + points;
	}
	BtrcCanvasShape path = {BTRC_CANVAS_PATH, 0.0, 0.0, 0.0, 0.0, 0.0, steps, count};
	*shape = path;
	return true;
}

static bool takeBox(Reader *reader, bool rounded, BtrcCanvasShape *shape) {
	const double *box = take(reader, rounded ? 5 : 4);
	if (!box || box[2] < 0.0 || box[3] < 0.0 || (rounded && box[4] < 0.0)) { reader->bad = true; return false; }
	BtrcCanvasShape boxed = {rounded ? BTRC_CANVAS_ROUNDED_RECT : BTRC_CANVAS_RECT, box[0], box[1], box[2], box[3], 0.0, NULL, 0};
	*shape = boxed;
	if (rounded) {
		double limit = (box[2] < box[3] ? box[2] : box[3]) / 2.0;
		shape->radius = box[4] < limit ? box[4] : limit;
		if (shape->radius <= 0.0) { shape->kind = BTRC_CANVAS_RECT; }
	}
	return true;
}

static bool channels(const double *rgba) {
	for (int index = 0; index < 4; ++index) { if (rgba[index] < 0.0 || rgba[index] > 255.0) { return false; } }
	return true;
}

static const BtrcCanvasStop *takeStops(Reader *reader, int *count) {
	*count = whole(reader, 2, BTRC_CANVAS_STOP_LIMIT);
	const double *numbers = take(reader, *count > 0 ? *count * 5 : 0);
	if (reader->bad) { return NULL; }
	double last = 0.0;
	for (int index = 0; index < *count; ++index) {
		const double *stop = numbers + index * 5;
		if (stop[0] < last || stop[0] > 1.0 || !channels(stop + 1)) { reader->bad = true; return NULL; }
		last = stop[0];
	}
	return (const BtrcCanvasStop *)numbers;
}

/* One pass serves both jobs: with no painter it only checks. */
static bool walk(const double *numbers, int count, const BtrcCanvasImage *images, int imageCount, const BtrcCanvasPainter *painter) {
	Reader reader = {numbers, count, 0, false};
	int saves = 0;
	char text[BTRC_CANVAS_TEXT_LIMIT + 1];
	while (!reader.bad && reader.at < reader.count) {
		int code = whole(&reader, BTRC_CANVAS_SAVE, BTRC_CANVAS_DRAW_IMAGE);
		BtrcCanvasShape shape;
		const double *operands;
		const BtrcCanvasStop *stops;
		int stopCount;
		switch (code) {
		case BTRC_CANVAS_SAVE:
			if (++saves > BTRC_CANVAS_SAVE_LIMIT) { reader.bad = true; break; }
			if (painter) { painter->save(painter->context); }
			break;
		case BTRC_CANVAS_RESTORE:
			if (--saves < 0) { reader.bad = true; break; }
			if (painter) { painter->restore(painter->context); }
			break;
		case BTRC_CANVAS_TRANSFORM:
			operands = take(&reader, 6);
			if (operands && painter) { painter->transform(painter->context, operands); }
			break;
		case BTRC_CANVAS_CLIP_RECT: case BTRC_CANVAS_FILL_RECT: case BTRC_CANVAS_STROKE_RECT:
		case BTRC_CANVAS_CLIP_ROUNDED_RECT: case BTRC_CANVAS_FILL_ROUNDED_RECT: case BTRC_CANVAS_STROKE_ROUNDED_RECT:
		case BTRC_CANVAS_CLIP_PATH: case BTRC_CANVAS_FILL_PATH: case BTRC_CANVAS_STROKE_PATH: {
			bool isPath = code == BTRC_CANVAS_CLIP_PATH || code == BTRC_CANVAS_FILL_PATH || code == BTRC_CANVAS_STROKE_PATH;
			bool rounded = code == BTRC_CANVAS_CLIP_ROUNDED_RECT || code == BTRC_CANVAS_FILL_ROUNDED_RECT || code == BTRC_CANVAS_STROKE_ROUNDED_RECT;
			if (!(isPath ? takePath(&reader, &shape) : takeBox(&reader, rounded, &shape)) || !painter) { break; }
			if (code == BTRC_CANVAS_CLIP_RECT || code == BTRC_CANVAS_CLIP_ROUNDED_RECT || code == BTRC_CANVAS_CLIP_PATH) { painter->clip(painter->context, &shape); }
			else if (code == BTRC_CANVAS_FILL_RECT || code == BTRC_CANVAS_FILL_ROUNDED_RECT || code == BTRC_CANVAS_FILL_PATH) { painter->fill(painter->context, &shape); }
			else { painter->stroke(painter->context, &shape); }
			break;
		}
		case BTRC_CANVAS_FILL_COLOR: case BTRC_CANVAS_STROKE_COLOR:
			operands = take(&reader, 4);
			if (operands && !channels(operands)) { reader.bad = true; }
			if (reader.bad || !painter) { break; }
			if (code == BTRC_CANVAS_FILL_COLOR) { painter->fillColor(painter->context, operands); } else { painter->strokeColor(painter->context, operands); }
			break;
		case BTRC_CANVAS_FILL_LINEAR: case BTRC_CANVAS_FILL_RADIAL: {
			bool radial = code == BTRC_CANVAS_FILL_RADIAL;
			operands = take(&reader, radial ? 3 : 4);
			stops = takeStops(&reader, &stopCount);
			if (!reader.bad && radial && operands[2] <= 0.0) { reader.bad = true; }
			if (reader.bad || !painter) { break; }
			if (radial) { painter->fillRadial(painter->context, operands, stops, stopCount); } else { painter->fillLinear(painter->context, operands, stops, stopCount); }
			break;
		}
		case BTRC_CANVAS_STROKE_WIDTH:
			operands = take(&reader, 1);
			if (operands && *operands <= 0.0) { reader.bad = true; }
			if (!reader.bad && painter) { painter->strokeWidth(painter->context, *operands); }
			break;
		case BTRC_CANVAS_FILL_TEXT: {
			operands = take(&reader, 3);
			int weight = whole(&reader, 400, 700);
			int length = whole(&reader, 0, BTRC_CANVAS_TEXT_LIMIT);
			const double *bytes = take(&reader, length);
			if (reader.bad || operands[2] < 8.0 || operands[2] > 256.0 || weight % 100 != 0) { reader.bad = true; break; }
			for (int index = 0; index < length; ++index) {
				if (bytes[index] < 1.0 || bytes[index] > 255.0 || bytes[index] != floor(bytes[index])) { reader.bad = true; break; }
				text[index] = (char)(unsigned char)bytes[index];
			}
			text[length] = '\0';
			if (!reader.bad && painter && length > 0) { painter->text(painter->context, text, operands[0], operands[1], operands[2], weight); }
			break;
		}
		case BTRC_CANVAS_DRAW_IMAGE: {
			int index = whole(&reader, 0, imageCount - 1);
			if (takeBox(&reader, false, &shape) && painter && shape.width > 0.0 && shape.height > 0.0) {
				painter->image(painter->context, index, &images[index], shape.x, shape.y, shape.width, shape.height);
			}
			break;
		}
		default:
			reader.bad = true;
		}
	}
	for (; painter && saves > 0; --saves) { painter->restore(painter->context); }
	return !reader.bad;
}

bool btrcCanvasListCheck(BtrcCanvasList *list) {
	if (list->refused || !walk(list->numbers, list->count, list->images, list->imageCount, NULL)) {
		btrcCanvasListReset(list);
		return false;
	}
	list->checked = true;
	return true;
}

void btrcCanvasListReplay(const BtrcCanvasList *list, const BtrcCanvasPainter *painter) {
	if (list->checked) { walk(list->numbers, list->count, list->images, list->imageCount, painter); }
}
