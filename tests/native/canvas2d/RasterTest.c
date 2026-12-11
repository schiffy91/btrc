/* Holds the portable canvas rasterizer to the scene of
 * tests/native/gui/canvas2d_view/Main.btrc: the same commands, the same
 * pixels, the same tolerances, at one and two pixels to a point. Text comes
 * from a stand-in engine that inks one block for each character.
 * Prints "ok" and exits 0, or the first pixel that is wrong. */
#include "../../../src/stdlib/UI/Native/Canvas2DRaster.h"

#include <math.h>
#include <stdarg.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

static void put(BtrcCanvasList *list, int count, ...) {
	va_list values;
	va_start(values, count);
	for (int index = 0; index < count; ++index) { btrcCanvasListNumber(list, va_arg(values, double)); }
	va_end(values);
}

static void fillColor(BtrcCanvasList *list, double red, double green, double blue, double alpha) { put(list, 5, (double)BTRC_CANVAS_FILL_COLOR, red, green, blue, alpha); }

static void stroke(BtrcCanvasList *list, double red, double green, double blue, double width) {
	put(list, 5, (double)BTRC_CANVAS_STROKE_COLOR, red, green, blue, 255.0);
	put(list, 2, (double)BTRC_CANVAS_STROKE_WIDTH, width);
}

static void fillRect(BtrcCanvasList *list, double x, double y, double width, double height) { put(list, 5, (double)BTRC_CANVAS_FILL_RECT, x, y, width, height); }

static void text(BtrcCanvasList *list, const char *utf8, double x, double y, double size, double weight) {
	put(list, 6, (double)BTRC_CANVAS_FILL_TEXT, x, y, size, weight, (double)strlen(utf8));
	for (const char *byte = utf8; *byte; ++byte) { put(list, 1, (double)(unsigned char)*byte); }
}

static const double M = (double)BTRC_CANVAS_MOVE, L = (double)BTRC_CANVAS_LINE, Q = (double)BTRC_CANVAS_QUAD, C = (double)BTRC_CANVAS_CUBIC, Z = (double)BTRC_CANVAS_CLOSE;

/* The scene of Main.btrc, command for command. */
static void scene(BtrcCanvasList *list) {
	unsigned char tile[4 * 4 * 4];
	static const unsigned char quarters[4][4] = {{200, 30, 30, 255}, {30, 160, 60, 255}, {30, 30, 200, 255}, {0, 0, 0, 255}};
	for (int y = 0; y < 4; ++y) { for (int x = 0; x < 4; ++x) { memcpy(tile + (y * 4 + x) * 4, quarters[(y / 2) * 2 + x / 2], 4); } }
	btrcCanvasListImage(list, tile, 4, 4);

	fillColor(list, 255.0, 255.0, 255.0, 255.0);
	fillRect(list, 0.0, 0.0, 320.0, 240.0);
	fillColor(list, 200.0, 30.0, 30.0, 255.0);
	fillRect(list, 20.0, 20.0, 60.0, 40.0);
	fillColor(list, 30.0, 160.0, 60.0, 255.0);
	put(list, 6, (double)BTRC_CANVAS_FILL_ROUNDED_RECT, 100.0, 20.0, 80.0, 60.0, 20.0);

	fillColor(list, 30.0, 30.0, 200.0, 255.0);
	put(list, 12, (double)BTRC_CANVAS_FILL_PATH, 10.0, M, 200.0, 20.0, L, 300.0, 20.0, L, 250.0, 90.0, Z);

	stroke(list, 0.0, 0.0, 0.0, 10.0);
	put(list, 8, (double)BTRC_CANVAS_STROKE_PATH, 6.0, M, 20.0, 100.0, L, 120.0, 100.0);

	put(list, 1, (double)BTRC_CANVAS_SAVE);
	put(list, 7, (double)BTRC_CANVAS_TRANSFORM, 1.0, 0.0, 0.0, 1.0, 160.0, 100.0);
	put(list, 7, (double)BTRC_CANVAS_TRANSFORM, cos(acos(-1.0) / 2.0), sin(acos(-1.0) / 2.0), -sin(acos(-1.0) / 2.0), cos(acos(-1.0) / 2.0), 0.0, 0.0);
	fillColor(list, 200.0, 0.0, 200.0, 255.0);
	fillRect(list, 0.0, 0.0, 40.0, 10.0);
	put(list, 1, (double)BTRC_CANVAS_RESTORE);
	fillColor(list, 30.0, 30.0, 200.0, 255.0);
	fillRect(list, 180.0, 100.0, 10.0, 10.0);

	put(list, 1, (double)BTRC_CANVAS_SAVE);
	put(list, 5, (double)BTRC_CANVAS_CLIP_RECT, 20.0, 130.0, 40.0, 40.0);
	fillColor(list, 0.0, 180.0, 180.0, 255.0);
	fillRect(list, 0.0, 120.0, 200.0, 80.0);
	put(list, 1, (double)BTRC_CANVAS_RESTORE);
	fillColor(list, 30.0, 30.0, 200.0, 255.0);

	put(list, 1, (double)BTRC_CANVAS_SAVE);
	put(list, 17, (double)BTRC_CANVAS_CLIP_PATH, 15.0, M, 100.0, 170.0, C, 100.0, 130.0, 160.0, 130.0, 160.0, 170.0, Q, 130.0, 190.0, 100.0, 170.0);
	fillColor(list, 240.0, 140.0, 0.0, 255.0);
	fillRect(list, 90.0, 120.0, 90.0, 80.0);
	put(list, 1, (double)BTRC_CANVAS_RESTORE);
	fillColor(list, 30.0, 30.0, 200.0, 255.0);

	put(list, 16, (double)BTRC_CANVAS_FILL_LINEAR, 200.0, 130.0, 300.0, 130.0, 2.0, 0.0, 255.0, 0.0, 0.0, 255.0, 1.0, 0.0, 0.0, 255.0, 255.0);
	fillRect(list, 200.0, 130.0, 100.0, 40.0);
	put(list, 15, (double)BTRC_CANVAS_FILL_RADIAL, 270.0, 205.0, 20.0, 2.0, 0.0, 0.0, 200.0, 0.0, 255.0, 1.0, 230.0, 230.0, 0.0, 255.0);
	fillRect(list, 240.0, 180.0, 60.0, 50.0);

	put(list, 6, (double)BTRC_CANVAS_DRAW_IMAGE, 0.0, 20.0, 180.0, 40.0, 40.0);
	fillColor(list, 0.0, 0.0, 0.0, 255.0);
	text(list, "HHHH", 80.0, 196.0, 32.0, 700.0);

	stroke(list, 120.0, 0.0, 120.0, 4.0);
	put(list, 6, (double)BTRC_CANVAS_STROKE_ROUNDED_RECT, 300.0, 100.0, 16.0, 16.0, 4.0);
}

/* A text engine for the test: each character is a block half its size wide
 * and seven tenths tall, standing on a baseline 0.95 of the size down. */
static int shaped, released;

static bool shape(void *context, const char *utf8, double size, int weight, double density, BtrcCanvasGlyphs *glyphs) {
	(void)context;
	if (weight != 700 && weight != 400) { return false; }
	int advance = (int)(size * density * 0.75), block = (int)(size * density * 0.5), tall = (int)(size * density * 0.7);
	int count = (int)strlen(utf8);
	int width = advance * count;
	unsigned char *pixels = calloc((size_t)width * (size_t)tall, 1);
	if (!pixels) { return false; }
	for (int y = 0; y < tall; ++y) { for (int index = 0; index < count; ++index) { memset(pixels + (size_t)y * (size_t)width + (size_t)(index * advance), 255, (size_t)block); } }
	*glyphs = (BtrcCanvasGlyphs){.pixels = pixels, .width = width, .height = tall, .left = 0, .top = -tall, .color = false, .ascent = size * 0.95, .owner = pixels};
	++shaped;
	return true;
}

static void release(void *context, BtrcCanvasGlyphs *glyphs) {
	(void)context;
	free(glyphs->owner);
	++released;
}

static const BtrcCanvasTextSource engine = {NULL, shape, release};

typedef struct Picture { unsigned char *rgba; int width, height, scale; } Picture;

static int failures;

static void expect(const Picture *picture, double x, double y, int red, int green, int blue, int slack, const char *what) {
	const unsigned char *pixel = picture->rgba + ((size_t)(int)(y * picture->scale) * (size_t)picture->width + (size_t)(int)(x * picture->scale)) * 4u;
	if (abs(pixel[0] - red) > slack || abs(pixel[1] - green) > slack || abs(pixel[2] - blue) > slack || pixel[3] != 255) {
		printf("scale %d, %s: (%g, %g) is %d %d %d %d, expected %d %d %d\n", picture->scale, what, x, y, pixel[0], pixel[1], pixel[2], pixel[3], red, green, blue);
		++failures;
	}
}

static int ink(const Picture *picture, int left, int top, int width, int height) {
	int count = 0;
	for (int y = top * picture->scale; y < (top + height) * picture->scale; ++y) {
		for (int x = left * picture->scale; x < (left + width) * picture->scale; ++x) {
			const unsigned char *pixel = picture->rgba + ((size_t)y * (size_t)picture->width + (size_t)x) * 4u;
			if (pixel[0] + pixel[1] + pixel[2] < 384) { ++count; }
		}
	}
	return count;
}

static void require(bool held, const char *what) {
	if (!held) { printf("%s\n", what); ++failures; }
}

/* The checks of Main.btrc's checkScene. */
static void checkScene(const Picture *image) {
	expect(image, 5.0, 5.0, 255, 255, 255, 3, "background");
	expect(image, 50.0, 40.0, 200, 30, 30, 3, "rectangle");
	expect(image, 85.0, 40.0, 255, 255, 255, 3, "beside the rectangle");
	expect(image, 140.0, 50.0, 30, 160, 60, 3, "rounded rectangle");
	expect(image, 102.0, 22.0, 255, 255, 255, 3, "outside a rounded corner");
	expect(image, 108.0, 28.0, 30, 160, 60, 3, "inside a rounded corner");
	expect(image, 250.0, 40.0, 30, 30, 200, 3, "path fill");
	expect(image, 210.0, 80.0, 255, 255, 255, 3, "beside the path");
	expect(image, 70.0, 100.0, 0, 0, 0, 3, "stroke");
	expect(image, 70.0, 97.0, 0, 0, 0, 3, "stroke width");
	expect(image, 70.0, 92.0, 255, 255, 255, 3, "above the stroke");
	expect(image, 17.0, 100.0, 0, 0, 0, 3, "round stroke end");
	expect(image, 155.0, 120.0, 200, 0, 200, 3, "rotated rectangle");
	expect(image, 170.0, 105.0, 255, 255, 255, 3, "where the rectangle was before turning");
	expect(image, 185.0, 105.0, 30, 30, 200, 3, "fill brought back by restore");
	expect(image, 40.0, 150.0, 0, 180, 180, 3, "clipped fill");
	expect(image, 70.0, 150.0, 255, 255, 255, 3, "outside the clip");
	expect(image, 130.0, 160.0, 240, 140, 0, 3, "fill clipped to a path");
	expect(image, 95.0, 135.0, 255, 255, 255, 3, "outside the path clip");
	expect(image, 203.0, 150.0, 247, 0, 8, 12, "gradient start");
	expect(image, 250.0, 150.0, 128, 0, 128, 12, "gradient middle");
	expect(image, 297.0, 150.0, 8, 0, 247, 12, "gradient end");
	expect(image, 270.0, 205.0, 0, 200, 0, 12, "radial gradient centre");
	expect(image, 243.0, 183.0, 230, 230, 0, 12, "beyond the radial gradient");
	expect(image, 25.0, 185.0, 200, 30, 30, 3, "image top left");
	expect(image, 55.0, 185.0, 30, 160, 60, 3, "image top right");
	expect(image, 25.0, 215.0, 30, 30, 200, 3, "image bottom left");
	expect(image, 55.0, 215.0, 0, 0, 0, 3, "image bottom right");
	expect(image, 300.0, 108.0, 120, 0, 120, 3, "rounded stroke");
	expect(image, 308.0, 108.0, 255, 255, 255, 3, "inside the rounded stroke");
	int inked = ink(image, 80, 196, 120, 40);
	if (inked < 400 * image->scale * image->scale || inked > 2600 * image->scale * image->scale) { printf("scale %d: text covers %d pixels\n", image->scale, inked); ++failures; }
	require(ink(image, 80, 186, 120, 9) == 0, "text reaches above its line");
}

/* What the scene's pixels cannot say: edges are anti-aliased, round ends are
 * round, colours mix through alpha, and nothing is drawn outside a clip. */
static void checkEdges(void) {
	BtrcCanvasList list = {0};
	fillColor(&list, 255.0, 255.0, 255.0, 255.0);
	fillRect(&list, 0.0, 0.0, 64.0, 64.0);
	/* Half a pixel of black over white is mid grey. */
	fillColor(&list, 0.0, 0.0, 0.0, 255.0);
	fillRect(&list, 4.5, 4.0, 8.0, 8.0);
	/* Half-transparent red over white. */
	fillColor(&list, 255.0, 0.0, 0.0, 128.0);
	fillRect(&list, 20.0, 4.0, 8.0, 8.0);
	/* A diagonal edge through pixel centres. */
	fillColor(&list, 0.0, 0.0, 0.0, 255.0);
	put(&list, 12, (double)BTRC_CANVAS_FILL_PATH, 10.0, M, 32.0, 4.0, L, 48.0, 4.0, L, 32.0, 20.0, Z);
	/* Two figures wound the same way overlap and stay solid; one wound the other way cuts a hole. */
	put(&list, 28, (double)BTRC_CANVAS_FILL_PATH, 26.0, M, 4.0, 24.0, L, 20.0, 24.0, L, 20.0, 40.0, L, 4.0, 40.0, Z, M, 8.0, 28.0, L, 16.0, 28.0, L, 16.0, 36.0, L, 8.0, 36.0, Z);
	put(&list, 28, (double)BTRC_CANVAS_FILL_PATH, 26.0, M, 28.0, 24.0, L, 44.0, 24.0, L, 44.0, 40.0, L, 28.0, 40.0, Z, M, 32.0, 28.0, L, 32.0, 36.0, L, 40.0, 36.0, L, 40.0, 28.0, Z);
	/* A dot: a line of no length with round ends. */
	stroke(&list, 0.0, 0.0, 0.0, 8.0);
	put(&list, 8, (double)BTRC_CANVAS_STROKE_PATH, 6.0, M, 56.0, 8.0, L, 56.0, 8.0);
	/* A bend: the outside of a round join is filled, its far corner is not. */
	put(&list, 11, (double)BTRC_CANVAS_STROKE_PATH, 9.0, M, 8.0, 48.0, L, 24.0, 48.0, L, 24.0, 60.0);
	/* An empty clip shows nothing. */
	put(&list, 1, (double)BTRC_CANVAS_SAVE);
	put(&list, 2, (double)BTRC_CANVAS_CLIP_PATH, 0.0);
	fillRect(&list, 0.0, 0.0, 64.0, 64.0);
	put(&list, 1, (double)BTRC_CANVAS_RESTORE);
	/* Turned text goes through the resampling path, under a gradient and a clip. A save is left open. */
	put(&list, 1, (double)BTRC_CANVAS_SAVE);
	put(&list, 5, (double)BTRC_CANVAS_CLIP_RECT, 40.0, 40.0, 24.0, 24.0);
	put(&list, 7, (double)BTRC_CANVAS_TRANSFORM, 0.8, 0.6, -0.6, 0.8, 50.0, 42.0);
	put(&list, 16, (double)BTRC_CANVAS_FILL_LINEAR, 0.0, 0.0, 20.0, 0.0, 2.0, 0.0, 255.0, 0.0, 0.0, 255.0, 1.0, 0.0, 0.0, 255.0, 255.0);
	text(&list, "HH", 0.0, 0.0, 12.0, 400.0);
	require(btrcCanvasListCheck(&list), "the edge list is refused");
	unsigned char *rgba = malloc(64 * 64 * 4);
	require(rgba && btrcCanvasRasterize(&list, rgba, 64, 64, 1.0, &engine), "the edge list does not draw");
	Picture picture = {rgba, 64, 64, 1};
	expect(&picture, 4.0, 8.0, 128, 128, 128, 2, "half-covered pixel");
	expect(&picture, 12.0, 8.0, 128, 128, 128, 2, "half-covered far pixel");
	expect(&picture, 8.0, 8.0, 0, 0, 0, 0, "fully covered pixel");
	expect(&picture, 24.0, 8.0, 255, 127, 127, 2, "half-transparent fill");
	expect(&picture, 39.0, 12.0, 128, 128, 128, 3, "pixel a diagonal edge halves");
	expect(&picture, 34.0, 8.0, 0, 0, 0, 0, "inside the diagonal");
	expect(&picture, 44.0, 16.0, 255, 255, 255, 0, "outside the diagonal");
	expect(&picture, 12.0, 32.0, 0, 0, 0, 0, "figures wound the same way");
	expect(&picture, 36.0, 32.0, 255, 255, 255, 0, "a figure wound the other way");
	expect(&picture, 30.0, 32.0, 0, 0, 0, 0, "around the hole");
	expect(&picture, 56.0, 8.0, 0, 0, 0, 0, "dot");
	expect(&picture, 58.0, 6.0, 0, 0, 0, 0, "inside the dot");
	expect(&picture, 59.0, 4.0, 255, 255, 255, 0, "the corner a round dot leaves");
	expect(&picture, 26.0, 46.0, 0, 0, 0, 0, "outside of a round join");
	expect(&picture, 27.0, 44.0, 255, 255, 255, 0, "the corner a round join leaves");
	expect(&picture, 2.0, 2.0, 255, 255, 255, 0, "after an empty clip");
	require(ink(&picture, 40, 40, 24, 24) > 20, "turned text left no ink");
	require(ink(&picture, 30, 41, 9, 22) == 0, "turned text escaped its clip");
	btrcCanvasListReset(&list);

	/* An unchecked list draws nothing, and the surface comes back transparent. */
	fillRect(&list, 0.0, 0.0, 64.0, 64.0);
	require(btrcCanvasRasterize(&list, rgba, 64, 64, 1.0, &engine), "an unchecked list fails");
	require(rgba[3] == 0 && rgba[64 * 32 * 4 + 3] == 0, "an unchecked list drew");
	/* A surface with no size is refused. */
	require(!btrcCanvasRasterize(&list, rgba, 0, 64, 1.0, &engine), "an empty surface is accepted");
	/* Where nothing is drawn the surface stays transparent, and partly covered colour comes back straight. */
	require(btrcCanvasListCheck(&list), "a single rectangle is refused");
	btrcCanvasListReset(&list);
	fillColor(&list, 200.0, 100.0, 50.0, 255.0);
	fillRect(&list, 8.5, 8.0, 8.0, 8.0);
	require(btrcCanvasListCheck(&list) && btrcCanvasRasterize(&list, rgba, 64, 64, 1.0, NULL), "the transparent list does not draw");
	const unsigned char *edge = rgba + (8 * 64 + 8) * 4, *clear = rgba + (8 * 64 + 4) * 4;
	require(clear[3] == 0, "an untouched pixel is not transparent");
	require(abs(edge[3] - 128) <= 1 && abs(edge[0] - 200) <= 2 && abs(edge[1] - 100) <= 2 && abs(edge[2] - 50) <= 2, "a half-covered pixel over nothing lost its colour");
	btrcCanvasListReset(&list);
	free(rgba);
}

int main(void) {
	for (int scale = 1; scale <= 2; ++scale) {
		BtrcCanvasList list = {0};
		scene(&list);
		require(btrcCanvasListCheck(&list), "the scene is refused");
		Picture picture = {malloc((size_t)(320 * scale) * (size_t)(240 * scale) * 4u), 320 * scale, 240 * scale, scale};
		require(picture.rgba && btrcCanvasRasterize(&list, picture.rgba, picture.width, picture.height, (double)scale, &engine), "the scene does not draw");
		checkScene(&picture);
		free(picture.rgba);
		btrcCanvasListReset(&list);
	}
	checkEdges();
	require(shaped == released && shaped == 3, "text runs were not all released");
	if (failures) { printf("%d failed\n", failures); return 1; }
	printf("ok\n");
	return 0;
}
